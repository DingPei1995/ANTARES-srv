"""NOTE (2026-12-04): the ARPES viewer buttons used by steps 4-6 (Go to the cursor, Line -> SRn) are removed: those
steps need rewriting before this script is run again.

The screenshots of the user guide (ANTARES-srv docs/beamtime_assistant/images), taken on the digital twin, offscreen, with ARPES viewer (the
bundled experimental version) started through its agent bridge as the program does:

    QT_QPA_PLATFORM=offscreen python src/beamtime_assistant/twin/screenshots.py

Each step is driven as a person would: the main panel, the sample configurations of the folder and the chosen one
in the Samples tab, Targets & positions with the first position, the twin's scans opened in ARPES viewer, the cursor set there and its "Go to the cursor"
button pressed, a line drawn with Plot tools on the map and "Line -> SRn" pressed, the AI assistant panel, the
agent's window, the twin's own window."""
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "docs", "beamtime_assistant", "images")   # ANTARES-srv/docs
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ARPES_VIEWER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bta_av_")

import matplotlib  # noqa: E402

matplotlib.rcdefaults()             # matplotlib's own defaults (100 dpi): a site matplotlibrc must not scale the plots

from beamtime_assistant.ui._qt import QtWidgets  # noqa: E402


def pump(app, s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(widget, name, app):
    pump(app, 1.8)                       # Python Control's poller reads once a second
    widget.grab().save(os.path.join(OUT, name))
    print("saved", name)


def viewer_shot(link, title_part, name, attr=None):
    """A window of ARPES viewer (the newest visible one whose title holds title_part); with attr, that attribute
    of it (e.g. its "next positions" dialog)."""
    path = os.path.join(OUT, name)
    out = link.python_code(
        "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if x.isVisible() and "
        f"{title_part!r} in x.windowTitle()]\n"
        f"w = getattr(w[-1], {attr!r}, None) if w and {attr!r} else (w[-1] if w else None)\n"
        f"w.grab().save({path!r}) if w is not None else print('no window {title_part} {attr}')\n")
    print("saved", name, out.strip())


def viewer_later(link, code, app, wait=None, timeout=60):
    """Run code in ARPES viewer once the bridge request has returned (a button that asks the workbench must not
    be pressed while the workbench waits for the bridge), then let the workbench answer."""
    body = "\n".join("    " + ln for ln in code.strip().splitlines())
    link.python_code("from PyQt5 import QtCore\n"
                     f"def _later():\n{body}\n"
                     "QtCore.QTimer.singleShot(300, _later)\n")
    end = time.time() + timeout
    pump(app, 0.6)
    while wait is not None and not wait() and time.time() < end:
        pump(app, 0.2)
    pump(app, 1.0)


def wait_twin(twin, app, timeout=120):
    end = time.time() + timeout
    pump(app, 0.3)
    while time.time() < end and "Moving" in twin.status.text():
        pump(app, 0.2)
    pump(app, 1.5)


def main():
    os.makedirs(OUT, exist_ok=True)
    for old in os.listdir(OUT):
        if old.endswith(".png"):
            os.remove(os.path.join(OUT, old))
    data = tempfile.mkdtemp(prefix="bta_guide_")
    app = QtWidgets.QApplication([])
    from beamtime_assistant.assistant import Assistant
    from beamtime_assistant.ui import workbench
    from beamtime_assistant.ui.main_panel import MainPanel
    from beamtime_assistant.twin.app import TWIN_CARD
    a = Assistant(overrides={"data_folder": data, "autonomy": "L1", "backend": "twin"})
    info = a.world.write_inputs()
    configs = os.path.join(data, "Configs", "Run5")              # a sample configuration in a subfolder of the project
    os.makedirs(configs)
    config = os.path.join(configs, "plate_A.json")
    shutil.copyfile(info["session"], config)
    # 0. the main panel: Data storage at the top (no connection needed with the twin: a local data folder), Current
    #    optics and the cards
    panel = MainPanel(a, extra=[TWIN_CARD], heights=True, confirm=False, guard=None)
    panel.ask_config = lambda parent: config
    panel.resize(1100, 760)
    panel.show()
    shot(panel, "00_main_panel.png", app)
    # 1. Samples & devices: the sample configurations of the connected folder
    dlg = workbench.SampleConfigDialog(workbench.sample_configs(None, data), data, None, "")
    dlg.show()
    shot(dlg, "01_setup.png", app)
    dlg.close()
    # 2. the chosen configuration shown (display only; Set SN by eye); heights accurate
    qa = panel.open_samples()
    qa.resize(1500, 900)
    shot(qa, "02_samples.png", app)
    qa.done_button.click()
    pump(app, 1.0)
    window, dock, link = panel.chamber.show(), panel.positions, panel.link
    targets = panel.targets                              # Targets & positions: QuickAlignment's own window
    targets.resize(1500, 950)
    twin = panel.open_extra("twin")
    window.resize(1500, 950)
    panel.start_viewer()
    while not panel.viewer_up:
        pump(app, 0.5)
    pump(app, 1.0)
    viewer_shot(link, "experimental version", "03_arpes_viewer.png")
    # 3. Targets & positions: QuickAlignment's Stage & Optics on the plate, with the first position of FlakeA
    #    (heights accurate) in its fields (the twin's window moves there)
    dock.target.setCurrentText("FlakeA")
    dock.first_position()
    dock.fresh = True
    panel._reveal_positions()
    pump(app, 0.5)
    shot(targets, "04_first_position.png", app)
    # 4. the twin there + a coarse SPEM, opened in ARPES viewer; the cursor on the brightest flake, Go to
    twin.twin_do("rough")
    wait_twin(twin, app)
    pick = ("import numpy as np\n"
            "from arpes_viewer.ui.viewers.windows import SpatialScanWindow\n"
            "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if isinstance(x, SpatialScanWindow) "
            "and x.isVisible()][-1]\n"
            "s = w.data.scan\n"
            "img = np.asarray(w._spatial_map, float)\n"
            "{select}\n"
            "w.spatial_view.set_cursor_position(float(s.x[c]), float(s.y[r]))\n"
            "w._on_cursor_moved(r, c)\n")
    brightest = ("from scipy.ndimage import gaussian_filter\n"
                 "g = gaussian_filter(img, 1.0); g[:2] = g[-2:] = 0; g[:, :2] = g[:, -2:] = 0\n"
                 "r, c = np.unravel_index(int(np.argmax(g)), g.shape)")
    edge = ("from scipy.ndimage import gaussian_filter\n"
            "gy, gx = np.gradient(gaussian_filter(img, 1.0)); g = np.hypot(gx, gy)\n"
            "g[:2] = g[-2:] = 0; g[:, :2] = g[:, -2:] = 0\n"
            "r, c = np.unravel_index(int(np.argmax(g)), g.shape)")
    press_goto = ("from arpes_viewer.ui.viewers.windows import SpatialScanWindow\n"
                  "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if isinstance(x, SpatialScanWindow) "
                  "and x.isVisible()][-1]\n"
                  "[b for b in w.findChildren(QtWidgets.QPushButton) if 'Targets & positions' in b.text()][0].click()\n")

    def answered(before):
        return lambda: dock.last is not before and dock.last is not None

    out = link.python_code(pick.format(select=brightest))
    if out.strip():
        print(out[-400:])
    before = dock.last
    viewer_later(link, press_goto, app, answered(before))
    viewer_shot(link, "spatial map", "05_viewer_spem_goto.png")
    viewer_shot(link, "spatial map", "06_viewer_next_positions.png", "_bta_result")
    shot(window, "07_motor_positions.png", app)
    # 5. there + a piezo SPEM; the cursor on an edge, Go to
    twin.twin_do("fine")
    wait_twin(twin, app)
    link.python_code(pick.format(select=edge))
    before = dock.last
    viewer_later(link, press_goto, app, answered(before))
    viewer_shot(link, "spatial map", "08_viewer_fine_spem_goto.png")
    shot(targets, "09_positions_fine_spem.png", app)
    # 6. there + a map; a line drawn with Plot tools along a direction of the contour, Line -> SRn
    twin.twin_do("map")
    wait_twin(twin, app)
    link.python_code(
        "from arpes_viewer.ui.viewers.windows import ContourWindow\n"
        "from arpes_viewer.ui.viewers.plot_tools import Guide, open_plot_tools\n"
        "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if isinstance(x, ContourWindow) "
        "and x.isVisible()][-1]\n"
        "d = open_plot_tools(w)\n"
        "d.add(Guide(kind='angled', x=0.0, y=0.0, angle=73.0, color='#ff3b30', width=2.0, style='solid'))\n"
        "d.move(w.x() + w.width() + 10, w.y())\n")
    pump(app, 0.5)
    viewer_shot(link, "[map]", "10_viewer_map_line.png")
    viewer_shot(link, "Plot tools", "11_viewer_plot_tools.png")
    before = dock.last
    viewer_later(link,
                 "from arpes_viewer.ui.viewers.windows import ContourWindow\n"
                 "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if isinstance(x, ContourWindow) "
                 "and x.isVisible()][-1]\n"
                 "b = [b for b in w.findChildren(QtWidgets.QToolButton) if 'SRn' in b.text()][0]\n"
                 "b.menu().actions()[0].trigger()\n", app, answered(before))
    viewer_shot(link, "[map]", "12_viewer_line_to_srn.png", "_bta_result")
    shot(targets, "13_positions_rotation.png", app)
    shot(twin, "16_twin_window.png", app)
    # 7. an AI app works through the MCP server: its steps run in the workbench (as the server forwards them); the
    #    person approves the move in the agent window
    svc = dock.agent
    a.approval_wait_s = a.agent_approval_wait_s = 0.05     # run_step does not wait: the person approves below
    svc.call("status")
    svc.call("next_actions")
    svc.call("run_step", {"action": "set_targets", "args": {"names": ["FlakeA", "FlakeB"]},
                          "why": "the person chose FlakeA and FlakeB"})
    a.exp.measure_plan = [{"kind": "map"}]
    svc.call("run_step", {"action": "start", "why": "begin with the first target"})
    svc.call("run_step", {"action": "go_to_target", "why": "FlakeA: to its predicted position, piezo centred"})
    pid = a.proposals.pending()[0].id
    a.proposals.decide(pid, True, "person")
    svc.call("wait_approval", {"proposal": pid})
    svc.call("run_step", {"action": "spem_rough", "why": "find FlakeA on a coarse SPEM"})
    pump(app, 1.0)
    # 8. the AI assistant: a window of the main panel, monitoring the cards; the agent's steps with the motors moved
    w = panel.open_assistant()
    w.resize(1300, 900)
    w.table.selectRow(5)
    shot(w, "14_ai_assistant.png", app)
    # 9. the agent window, come up by itself: the coarse SPEM waits for approval
    m = dock._approvals
    m.resize(1500, 950)
    pump(app, 0.5)
    shot(m, "15_agent_window.png", app)
    # 10. Data acquisition: Python Control's launcher and its Map/Cut window (simulated devices on the twin)
    from acquisition import engine
    engine.RESULTS = os.path.join(data, "scan_results")          # not into Python Control's scan_results/
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    panel.acq.context().bind_viewer = False
    launcher = panel.open_acquisition()
    launcher.resize(1100, 820)
    shot(launcher, "17_data_acquisition.png", app)
    mapcut = launcher.open_key("map_cut")
    mapcut.resize(1460, 900)
    pump(app, 1.0)
    shot(mapcut, "18_map_cut.png", app)
    link.close()
    shutil.rmtree(data, ignore_errors=True)
    os._exit(0)                          # Python Control's panel asks before closing: leave without closing it


if __name__ == "__main__":
    main()
