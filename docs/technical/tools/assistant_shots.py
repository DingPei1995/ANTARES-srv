# -*- coding: utf-8 -*-
"""Screenshots of the Beamtime Assistant for the technical document (figures/en/bta_*.png), off-screen.

    QT_QPA_PLATFORM=offscreen python assistant_shots.py

The digital twin is only the backend here (simulated beamline, a ready sample configuration); nothing of the twin
is changed (it is frozen, programs/beamtime_assistant/src/beamtime_assistant/twin/README.md). The user guide's
images are made by twin/screenshots.py, not by this script.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "figures", "en")
TMP = tempfile.mkdtemp(prefix="bta_doc_")
for name, value in (("ANTARES_OPTICS_FILE", "optics.json"), ("ANTARES_RUCHE_LINK_FILE", "link.json"),
                    ("BTA_LINK_FILE", "workbench.json"), ("ARPES_VIEWER_CONFIG_DIR", "av")):
    os.environ[name] = os.path.join(TMP, value)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(REPO, "programs", "beamtime_assistant", "src"))

import matplotlib  # noqa: E402

matplotlib.rcdefaults()             # matplotlib's own defaults (100 dpi): a site matplotlibrc must not scale the plots


def pump(app, seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(widget, name, app, size=None):
    if size:
        widget.resize(*size)
    widget.show()
    pump(app, 0.6)
    widget.grab().save(os.path.join(OUT, name))
    print("saved", name)


def main():
    from beamtime_assistant.ui._qt import application
    app = application([])
    from beamtime_assistant.assistant import Assistant
    from beamtime_assistant.ui.main_panel import MainPanel
    os.makedirs(OUT, exist_ok=True)
    a = Assistant(overrides={"data_folder": os.path.join(TMP, "data"), "backend": "twin", "autonomy": "L1"})
    info = a.world.write_inputs()
    configs = os.path.join(a.data.path, "Configs", "Run5")
    os.makedirs(configs)
    config = os.path.join(configs, "plate_A.json")
    with open(info["session"], "rb") as src, open(config, "wb") as dst:
        dst.write(src.read())
    panel = MainPanel(a, heights=True, confirm=False, guard=None)
    panel.ask_config = lambda parent: config
    panel.set_optic("capillary")
    shot(panel, "bta_main_panel.png", app, (1180, 860))
    qa = panel.open_samples()
    panel.refresh()
    shot(qa, "bta_samples.png", app, (1450, 860))
    shot(panel, "bta_main_panel_config.png", app, (1180, 860))
    qa.done_button.click()
    pump(app)
    t = panel.targets
    t.read_stage_button.click()
    shot(t, "bta_targets.png", app, (1500, 980))
    launcher = panel.open_acquisition()
    shot(launcher, "bta_data_acquisition.png", app, (1100, 820))
    panel.shutdown()
    os._exit(0)                                         # Python Control's windows ask before closing


if __name__ == "__main__":
    main()
