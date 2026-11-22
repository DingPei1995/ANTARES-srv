"""The screenshots of the user guide (docs/images), taken on the digital twin, offscreen, with ARPES viewer (the
bundled experiment version) started through its agent bridge as the program does:

    QT_QPA_PLATFORM=offscreen python devtools/screenshots.py

Each step is driven as a person would: QuickAlignment's start and Samples tab, the first position, the twin's
scans opened in ARPES viewer, the red target / the sample rotation set there, the ANTARES dock's answers."""
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = os.path.join(ROOT, "docs", "images")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ARPES_VIEWER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bta_av_")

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


def viewer_shot(link, title_part, name):
    path = os.path.join(OUT, name)
    link.python_code(
        "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if x.isVisible() and "
        f"{title_part!r} in x.windowTitle()]\n"
        f"w[-1].grab().save({path!r}) if w else print('no window {title_part}')\n")
    print("saved", name)


def wait_dock(dock, app, timeout=120):
    end = time.time() + timeout
    pump(app, 0.3)
    while time.time() < end and "moving" in dock.status.text():
        pump(app, 0.2)
    pump(app, 1.0)


def main():
    os.makedirs(OUT, exist_ok=True)
    data = tempfile.mkdtemp(prefix="bta_guide_")
    app = QtWidgets.QApplication([])
    from beamtime_assistant.assistant import Assistant
    from beamtime_assistant.ui import workbench
    from beamtime_assistant._vendor.quickalignment.core.geometry import STANDARD_PLATE
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    from beamtime_assistant._vendor.quickalignment.ui.plate_choice import PlateChoiceDialog
    from beamtime_assistant.ui.monitor import MonitorWindow
    a = Assistant(overrides={"data_folder": data, "autonomy": "L1"})
    info = a.world.write_inputs()
    # 1. QuickAlignment's start dialog
    dlg = PlateChoiceDialog(STANDARD_PLATE, None, "capillary")
    dlg.show()
    shot(dlg, "01_plate_and_optic.png", app)
    dlg.close()
    # 2. the Samples tab (the twin's plate as a person would have marked it)
    state = workbench.run_beamtime(a, STANDARD_PLATE, "capillary", data, show=False)
    qa = state["samples"]
    qa.set_session(Session.load(info["session"]))
    qa.resize(1500, 900)
    qa.show()
    shot(qa, "02_samples.png", app)
    done = [b for b in qa.statusBar().findChildren(QtWidgets.QPushButton) if "done" in b.text()][0]
    done.click()
    pump(app, 1.0)
    window, dock, link = state["window"], state["dock"], state["link"]
    window.resize(1750, 950)
    window.show()
    dock.open_viewer()
    pump(app, 1.0)
    # 3. the first position of FlakeA (H known)
    dock.target.setCurrentText("FlakeA")
    dock.first_position(known=True)
    shot(window, "03_first_position.png", app)
    # 4. the twin there + a coarse SPEM, opened in ARPES viewer; the red target on the brightest flake
    dock.twin_do("rough")
    wait_dock(dock, app)
    viewer_shot(link, "ARPES viewer v", "04_arpes_viewer.png")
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
    out = link.python_code(pick.format(select=brightest))
    if out.strip():
        print(out[-400:])
    pump(app, 0.5)
    viewer_shot(link, "spatial map", "05_viewer_coarse_spem_target.png")
    dock.read()
    dock.compute("goto")
    shot(window, "06_goto_from_coarse_spem.png", app)
    # 5. there + a piezo SPEM; the red target on an edge
    dock.twin_do("fine")
    wait_dock(dock, app)
    dock.read()
    link.python_code(pick.format(select=edge))
    pump(app, 0.5)
    viewer_shot(link, "spatial map", "07_viewer_fine_spem_target.png")
    dock.read()
    dock.compute("goto")
    shot(window, "08_goto_from_fine_spem.png", app)
    # 6. there + a map; ARPES viewer's k conversion with a sample rotation (as Set rotation from contour gives)
    dock.twin_do("map")
    wait_dock(dock, app)
    link.python_code(
        "from arpes_viewer.ui.viewers.windows import ContourWindow\n"
        "w = [x for x in QtWidgets.QApplication.topLevelWidgets() if isinstance(x, ContourWindow) "
        "and x.isVisible()][-1]\n"
        "w.open_k_conversion()\n"
        "QtWidgets.QApplication.processEvents()\n"
        "w._kconv_dialog.azimuth_box.setValue(-17.0)\n")
    pump(app, 0.5)
    viewer_shot(link, "[map]", "09_viewer_map.png")
    viewer_shot(link, "Convert map to momentum", "10_viewer_k_conversion.png")
    dock.read()
    dock.compute("rotation")
    shot(window, "11_rotation_to_srn.png", app)
    # 7. the agent's window
    m = MonitorWindow(a)
    m.resize(1500, 950)
    m.show()
    a.exp.run("set_targets", names=["FlakeA", "FlakeB"])
    a.exp.measure_plan = [{"kind": "map"}]
    a.exp.run("start")
    a.approval_wait_s = 0.05
    a.exp.run("go_to_target")
    m._say("agent", "FlakeA: I move to its predicted position (ST, SZ, SN on the analyser focus, piezo centred, "
                    "optic in focus). Waiting for your approval.")
    pump(app, 0.5)
    shot(m, "12_agent_window.png", app)
    m.close()
    link.close()
    shutil.rmtree(data, ignore_errors=True)
    os._exit(0)                          # Python Control's panel asks before closing: leave without closing it


if __name__ == "__main__":
    main()
