# -*- coding: utf-8 -*-
"""
Jive and Astor, the two standard Tango tools, started from the main panel
(as the COOX buttons that started workstation programs did).

They are the Java programs of the TangoRoot folder (the same folder as ATKPanel,
see runtime/atk.py), started with the same command lines as
TangoSetting/bin/win/jive.bat and astor.bat:

    Jive   javaw -cp <root>\\share\\java\\* jive3.MainPanel   [-r]        -r      = read-only database
    Astor  javaw -cp <root>\\share\\java\\* admin.astor.Astor [-db_ro]    -db_ro  = read-only database

Safety: Jive can edit the Tango database (device names, properties) and Astor
can start and stop device servers. Neither passes through this program.
  - read-only mode of this program on  -> always started read-only (-r / -db_ro);
  - read-only mode off                 -> the main panel asks: write access, or read-only.
Every start is written to logs/actions.log.

Status: command lines copied from the .bat files of TangoRoot 26.4.2. NOT yet tried on the operation PC.
"""
import os
import sys
import subprocess

from . import atk

TOOLS = {
    "jive": {"title": "Jive", "main_class": "jive3.MainPanel", "read_only_option": "-r", "jar": "*Jive*.jar",
             "what": "browse the Tango database: devices, servers, properties, attributes"},
    "astor": {"title": "Astor", "main_class": "admin.astor.Astor", "read_only_option": "-db_ro",
              "jar": "*Astor*.jar", "what": "the device servers of each host: running or not, start / stop"},
}


def command_line(tool, tango_root, read_only):
    spec = TOOLS[tool]
    script = atk.linux_script(tango_root, tool)
    if script:                                  # srv12: TangoRoot/bin/linux/jive, astor
        return [script] + ([spec["read_only_option"]] if read_only else [])
    java = atk.find_java()
    classpath = os.path.join(tango_root, "share", "java", "*")
    logback = os.path.join(tango_root, "share", "java", "logback.xml")
    args = [java, "-Dlogback.configurationFile=%s" % logback]
    if tool == "jive":                  # Jive opens ATKPanel for a device through this script
        args.append("-DATKPANEL=%s" % os.path.join(tango_root, "bin", "win", "atkpanelfromjive.bat"))
    args += ["-cp", classpath, spec["main_class"]]
    if read_only:
        args.append(spec["read_only_option"])
    return args


def start(tool, gateway, settings, read_only=True):
    """Start Jive or Astor. read_only is forced True while this program is read-only.
    Returns a short text for the status bar; raises atk.AtkError."""
    if tool not in TOOLS:
        raise atk.AtkError("Unknown tool %r (jive or astor)" % tool)
    backend = gateway.backend
    if backend.name != "tango":
        raise atk.AtkError("%s needs the real Tango system (the backend is '%s')." % (TOOLS[tool]["title"],
                                                                                     backend.name))
    read_only = read_only or gateway.read_only
    args = command_line(tool, atk.find_tango_root(settings), read_only)
    env = dict(os.environ, TANGO_HOST=backend.host)
    flags = 0x08000000 if sys.platform == "win32" else 0            # CREATE_NO_WINDOW
    try:
        subprocess.Popen(args, env=env, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise atk.AtkError("%s could not be started: %s" % (TOOLS[tool]["title"], exc))
    mode = "READ-ONLY (%s)" % TOOLS[tool]["read_only_option"] if read_only else "WRITE ACCESS"
    gateway.log_action("%s started, %s" % (TOOLS[tool]["title"].upper(), mode))
    return "%s started - %s" % (TOOLS[tool]["title"], "read-only" if read_only else "write access")


def availability(settings):
    """What the ATK buttons and the Jive / Astor cards need, without starting anything (API, tests)."""
    import glob
    out = {"tango_root": None, "java": None, "error": None, "jars": {}}
    try:
        root = atk.find_tango_root(settings)
        out["tango_root"] = root
        for name, pattern in (("atkpanel", "*ATKPanel*.jar"), ("jive", "*Jive*.jar"), ("astor", "*Astor*.jar"),
                              ("jtango", "*TangORB*.jar")):
            found = glob.glob(os.path.join(root, "share", "java", pattern))
            out["jars"][name] = os.path.basename(found[0]) if found else None
    except atk.AtkError as exc:
        out["error"] = str(exc)
    try:
        out["java"] = atk.find_java(settings=settings)
    except atk.AtkError as exc:
        out["error"] = (out["error"] + "\n" if out["error"] else "") + str(exc)
    return out
