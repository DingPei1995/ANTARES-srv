# -*- coding: utf-8 -*-
"""
Opens the standard Tango panel (ATKPanel) of a device, as the "Atk" buttons of
COOX did. ATKPanel is a separate Java program from the TangoRoot folder
(\\\\deviceservers\\tango-root on the operation PC; a copy is in ../TangoSetting).

    javaw -cp <tango_root>\\share\\java\\* atkpanel.MainPanel [-ro] <device>

IMPORTANT: ATKPanel talks to the device directly. What is done in it does not
pass through this program: no confirmation box, no logs/actions.log line, no
exclusive-group check. Therefore:
  - while this program is read-only, or the device is locked by an exclusive
    group, the panel is opened with ATKPanel's own read-only option (-ro);
  - otherwise the full panel is opened.
Every opening is written to logs/actions.log.

Status: the command line follows TangoSetting/bin/win/atkpanel.bat and the
options found in the ATKPanel 5.11 jar. NOT yet tried on the operation PC.
"""
import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ROOTS = [r"\\deviceservers\tango-root", os.path.join(os.path.dirname(ROOT), "TangoSetting")]
if sys.platform != "win32":                   # srv12: $TANGO_ROOT, /usr/Local/TangoRoot
    DEFAULT_ROOTS = [r for r in (os.environ.get("TANGO_ROOT"), "/usr/Local/TangoRoot") if r]


def linux_script(tango_root, name):
    """srv12: the start script of a Java tool (TangoRoot/bin/linux/<name>), or None."""
    if sys.platform == "win32":
        return None
    script = os.path.join(tango_root, "bin", "linux", name)
    return script if os.access(script, os.X_OK) else shutil.which(name)


SETTINGS = {}                 # set at start-up (ui/app.py) from config/settings.json


class AtkError(Exception):
    pass


def find_tango_root(settings):
    wanted = (settings or {}).get("tango_root") or ""
    for root in ([wanted] if wanted else DEFAULT_ROOTS):
        if root and (glob.glob(os.path.join(root, "share", "java", "*ATKPanel*.jar")) or
                     linux_script(root, "atkpanel")):
            return root
    raise AtkError("ATKPanel was not found. Looked in: %s.\nSet \"tango_root\" in config/settings.json to the "
                   "TangoRoot folder (the one that contains share\\java)." % ", ".join(
                       [wanted] if wanted else DEFAULT_ROOTS))


def find_java(console=False, settings=None):
    """javaw (no console window) or java. settings "java" may give the full path of javaw.exe."""
    wanted = (settings or SETTINGS or {}).get("java") or ""
    if wanted and os.path.exists(wanted):
        if console:
            other = os.path.join(os.path.dirname(wanted), "java.exe" if os.name == "nt" else "java")
            return other if os.path.exists(other) else wanted
        return wanted
    names = ("java", "javaw") if console else ("javaw", "java")
    java = shutil.which(names[0]) or shutil.which(names[1])
    if not java:
        raise AtkError("Java was not found (javaw / java is not in the PATH of this computer). "
                       "Set \"java\" in config/settings.json to the full path of javaw.exe.")
    return java


def command_line(device, tango_root, read_only):
    script = linux_script(tango_root, "atkpanel")
    if script:                                  # srv12: TangoRoot/bin/linux/atkpanel
        return [script] + (["-ro"] if read_only else []) + [device]
    java = find_java()
    classpath = os.path.join(tango_root, "share", "java", "*")
    logback = os.path.join(tango_root, "share", "java", "logback.xml")
    args = [java, "-Dlogback.configurationFile=%s" % logback, "-cp", classpath, "atkpanel.MainPanel"]
    if read_only:
        args.append("-ro")
    return args + [device]


def open_panel(device, gateway, settings):
    """Start ATKPanel for the device. Returns a short text for the status bar."""
    backend = gateway.backend
    if backend.name != "tango":
        raise AtkError("ATKPanel needs the real Tango system (the backend is '%s')." % backend.name)
    locked = gateway.read_only or bool(gateway.blocked_reason(device))
    args = command_line(device, find_tango_root(settings), locked)
    env = dict(os.environ, TANGO_HOST=backend.host)
    flags = 0x08000000 if sys.platform == "win32" else 0            # CREATE_NO_WINDOW
    try:
        subprocess.Popen(args, env=env, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise AtkError("ATKPanel could not be started: %s" % exc)
    mode = "READ-ONLY (-ro)" if locked else "FULL CONTROL (outside this program's confirmations and log)"
    gateway.log_action("ATKPANEL opened for %s, %s" % (device, mode))
    return "ATKPanel opened for %s - %s" % (device, "read-only" if locked else "full control")
