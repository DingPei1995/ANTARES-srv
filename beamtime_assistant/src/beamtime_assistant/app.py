"""The Beamtime Assistant on srv12 / srv11 (Tk): its main panel (ui/tk_main.py).

    python -m beamtime_assistant [--data FOLDER] [--motors file|tango] [--optic capillary|"zone plate + OSA"]

(or the launcher beamtime_assistant/BeamtimeAssistant.sh: double-click). Upstream's app.py (Qt) opens the same
cards; here the AI assistant and the digital twin are not shown until a local AI can be reached.
"""
import argparse
import os
import sys
import tkinter as tk

from . import settings as settings_module


def parse(argv):
    p = argparse.ArgumentParser(description="ANTARES Beamtime Assistant (srv12 / srv11)")
    p.add_argument("--data", help="the data folder of the beamtime (remembered from the last time otherwise)")
    p.add_argument("--motors", choices=("file", "tango"),
                   help="Motor positions: the experiment info of the file looked at (file) or the beamline (tango)")
    p.add_argument("--optic", choices=("capillary", "zone plate + OSA"), help="the focusing optic in use")
    return p.parse_args(argv)


def main(argv=None):
    args = parse(sys.argv[1:] if argv is None else argv)
    from .ui import tk_positions
    if tk_positions.PYTHON_VERSION not in sys.path:
        sys.path.append(tk_positions.PYTHON_VERSION)        # Python Control (python_version): widgets, panels
    import compat36
    compat36.boot()
    from runtime import single_instance
    from ui import app as pc_app
    from widgets import tkutil
    from .ui.tk_main import MainPanel, remembered_folder

    guard = single_instance.claim("beamtime-assistant")
    if guard is None:
        return 0                                            # already running: it was brought to the front
    overrides = {}
    folder = args.data or remembered_folder()
    if folder:
        overrides["data_folder"] = os.path.abspath(folder)
    if args.optic:
        overrides["optic"] = args.optic
    settings = settings_module.load(overrides=overrides)
    if settings.get("backend") == "twin":                   # hidden until a local AI can be reached
        settings["backend"] = "manual"
    if args.motors:
        settings.setdefault("python_control", {})["positions_from"] = args.motors
    root = pc_app.make_root()
    try:
        from .assistant import Assistant
        assistant = Assistant(settings=settings)
        panel = MainPanel(root, assistant)
    except Exception as exc:                                # noqa: BLE001
        import traceback
        traceback.print_exc()
        tkutil.error(root, "Beamtime Assistant", "Cannot start:\n%s" % exc)
        return 1
    guard.on_message = lambda _text: (panel.deiconify(), panel.lift())
    pc_app._start_pump(root, panel.chamber.ctx)

    def tick():
        guard.pump()
        root.after(300, tick)
    root.after(300, tick)
    root.mainloop()
    guard.close()
    from widgets import images
    images.clear()
    try:
        root.destroy()
    except tk.TclError:
        pass
    return 0
