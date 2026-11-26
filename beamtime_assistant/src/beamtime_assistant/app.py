"""The Beamtime Assistant on srv12 / srv11 (Tk): its main panel (ui/tk_main.py).

    python -m beamtime_assistant [--data FOLDER] [--motors tango|file] [--optic capillary|"zone plate + OSA"]

(or the launcher beamtime_assistant/BeamtimeAssistant.sh: double-click). Upstream's app.py (Qt) opens the same
cards; here the AI assistant and the digital twin are not shown until a local AI can be reached, and the beamline is
read through Tango only (nothing is sent: backend "tango", read only).
"""
import argparse
import os
import sys
import tkinter as tk

from . import settings as settings_module


def parse(argv):
    p = argparse.ArgumentParser(description="ANTARES Beamtime Assistant (srv12 / srv11)")
    p.add_argument("--data", help="the data folder of the beamtime (remembered from the last time otherwise)")
    p.add_argument("--motors", choices=("tango", "file"),
                   help="Motor positions: the beamline (tango, the default) or the experiment info of the file "
                        "looked at (file)")
    p.add_argument("--optic", choices=("capillary", "zone plate + OSA"), help="the focusing optic in use")
    return p.parse_args(argv)


WORK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "work")


def server_settings(args, folder=None):
    """The settings on the servers: the beamline through Tango, reading only (no twin, nothing sent: the next
    positions are numbers to set by hand); Motor positions from Tango unless --motors file. The journal and the
    plate session go to <repository>/data/work, not into the beamline's data folder."""
    overrides = {}
    if folder:
        overrides["data_folder"] = os.path.abspath(folder)
    if args.optic:
        overrides["optic"] = args.optic
    settings = settings_module.load(overrides=overrides)
    settings["backend"] = "tango"
    settings.setdefault("tango", {}).update(read_only=True, allow_unlock=False, agent_control_enabled=False)
    if not settings.get("work_folder"):
        settings["work_folder"] = WORK
    settings.setdefault("python_control", {})["positions_from"] = args.motors or "tango"
    return settings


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
    settings = server_settings(args, args.data or remembered_folder())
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
