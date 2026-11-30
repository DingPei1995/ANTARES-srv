# -*- coding: utf-8 -*-
"""
The Trend of the Tango Java tools (ATK): fr.esrf.tangoatk.widget.attribute.Trend, in the ATKWidget jar of
TangoRoot (the trend ATKPanel and Jive use). It is the program's trend on the real Tango system
(settings "trend_tool": "atk", the default); the Python trend window (ui/trend.py) stays for the simulation,
for "trend_tool": "python", and when the ATK Trend cannot be started.

    Linux    <tango_root>/bin/linux/atktrend <settings file>             (TangoRoot's own script)
    Windows  javaw -cp <tango_root>\\share\\java\\* fr.esrf.tangoatk.widget.attribute.Trend <settings file>

The settings file is ATK's own text format ("Save configuration" in the Trends window writes the same):
dv_number, dv<i>_name '<device>/<attribute>', dv<i>_selected (2 = Y1 left, 3 = Y2 right), dv<i>_linecolor r,g,b,
dv<i>_linewidth, refresh_time (ms), y1scale / y2scale (0 linear, 1 log), y1autoscale, y1min, y1max ...
Checked on srv11 (2026-11-30): atktrend with such a file opened the Trends window with the curves moving.

The ATK Trend only READS attributes: nothing can be sent from it, so it is allowed in read-only mode.
Files: config/trends/atk/ (written here; ATK's "Load / Save configuration" use the same format).
"""
import os
import subprocess
import sys
import time

from . import atk

CLASS = "fr.esrf.tangoatk.widget.attribute.Trend"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "config", "trends", "atk")
OUTPUT = os.path.join(ROOT, "logs", "atk_trend.out")
SELECTED = {"x": 1, "y1": 2, "y2": 3}


def _rgb(colour):
    """'#2563eb' -> '37,99,235' (ATK's colour format)."""
    text = str(colour or "").lstrip("#")
    try:
        return "%d,%d,%d" % (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except (ValueError, IndexError):
        return "0,0,0"


def _quote(text):
    return "'%s'" % str(text).replace("'", " ")


def settings_text(curves, interval_s=1.0, axes=None, title="ANTARES trend"):
    """ATK settings for curves [{"device", "attribute", "axis" (y1 / y2), "color", "width", "enabled"}].
    axes: {"y1": {"log", "auto", "min", "max", "unit"}, "y2": {...}} as the Python trend window keeps them."""
    lines = ["graph_title:%s" % _quote(title), "toolbar_visible:true", "tree_visible:true", "date_visible:true",
             "show_device_name:2", "refresh_time:%d" % max(100, int(round(float(interval_s) * 1000)))]
    for name in ("y1", "y2"):
        a = (axes or {}).get(name) or {}
        lines.append("%sscale:%d" % (name, 1 if a.get("log") else 0))
        lines.append("%sautoscale:%s" % (name, "false" if a.get("auto", True) is False else "true"))
        if a.get("auto", True) is False:
            lines.append("%smin:%r" % (name, float(a.get("min", 0.0))))
            lines.append("%smax:%r" % (name, float(a.get("max", 1.0))))
        if a.get("unit"):
            lines.append("%stitle:%s" % (name, _quote(a["unit"])))
    shown = [c for c in curves if c.get("enabled", True)]
    lines.append("dv_number:%d" % len(shown))
    for i, c in enumerate(shown):
        lines += ["dv%d_name:%s" % (i, _quote("%s/%s" % (c["device"], c["attribute"]))),
                  "dv%d_selected:%d" % (i, SELECTED.get(c.get("axis", "y1"), 2)),
                  "dv%d_linecolor:%s" % (i, _rgb(c.get("color"))),
                  "dv%d_linewidth:%d" % (i, max(1, int(round(float(c.get("width", 1)))))),
                  "dv%d_showminalarm:false" % i, "dv%d_showmaxalarm:false" % i]
    return "\n".join(lines) + "\n"


def write_settings(text, name=None):
    """Write the settings file in config/trends/atk/; returns its path."""
    os.makedirs(FOLDER, exist_ok=True)
    path = os.path.join(FOLDER, name or "trend_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def linux_script(tango_root):
    if sys.platform == "win32" or not tango_root:
        return None
    script = os.path.join(tango_root, "bin", "linux", "atktrend")
    return script if os.access(script, os.X_OK) else None


def command_line(tango_root, settings_file=None):
    script = linux_script(tango_root)
    if script:
        args = [script]
    else:
        classpath = os.path.join(tango_root, "share", "java", "*")
        logback = os.path.join(tango_root, "share", "java", "logback.xml")
        args = [atk.find_java(), "-Dlogback.configurationFile=%s" % logback, "-cp", classpath, CLASS]
    return args + ([settings_file] if settings_file else [])


def start(gateway, settings, settings_file=None, wait_s=2.0):
    """Start the ATK Trend (with a settings file, or empty). Returns a short text for the status bar; raises
    atk.AtkError when it cannot start (no Tango backend, no TangoRoot / Java, or it stopped within wait_s)."""
    backend = gateway.backend
    if backend.name != "tango":
        raise atk.AtkError("The ATK Trend needs the real Tango system (the backend is '%s')." % backend.name)
    args = command_line(atk.find_tango_root(settings), settings_file)
    env = dict(os.environ, TANGO_HOST=backend.host)
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    flags = 0x08000000 if sys.platform == "win32" else 0            # CREATE_NO_WINDOW
    try:
        with open(OUTPUT, "w", encoding="utf-8") as out:
            process = subprocess.Popen(args, env=env, creationflags=flags, close_fds=True,
                                       stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    except OSError as exc:
        raise atk.AtkError("The ATK Trend could not be started: %s" % exc)
    deadline = time.time() + wait_s
    while time.time() < deadline and process.poll() is None:
        time.sleep(0.1)
    if process.poll() is not None and process.returncode != 0:
        try:
            tail = open(OUTPUT, encoding="utf-8", errors="replace").read()[-600:]
        except OSError:
            tail = ""
        raise atk.AtkError("The ATK Trend stopped at once (exit code %s).\n%s" % (process.returncode, tail.strip()))
    gateway.log_action("ATK TREND started%s" % (" with %s" % settings_file if settings_file else ""))
    return "ATK Trend started" + (" (%s)" % os.path.basename(settings_file) if settings_file else "")
