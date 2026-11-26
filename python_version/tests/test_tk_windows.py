# -*- coding: utf-8 -*-
"""Every Tk window of python_version on the simulated devices (needs a display: xvfb-run)."""
import os
import tempfile
import time

import pytest

tk = pytest.importorskip("tkinter")
if not os.environ.get("DISPLAY"):
    pytest.skip("no display (run under xvfb-run)", allow_module_level=True)


@pytest.fixture()
def env(monkeypatch):
    from acquisition import engine
    from tango_access import gateway as gateway_module
    tmp = tempfile.mkdtemp(prefix="antares_tk_")
    os.makedirs(os.path.join(tmp, "logs"))
    monkeypatch.setattr(gateway_module, "ROOT", tmp)
    monkeypatch.setattr(engine, "RESULTS", os.path.join(tmp, "scan_results"))
    monkeypatch.setattr(engine, "LIVE_DIR", os.path.join(tmp, "scan_results", "_live"))
    from widgets import tkutil
    dialogs = []

    def hook(kind, title, text, **kw):
        dialogs.append((kind, title, text))
        return kw["choices"][0] if kind == "choice" else True
    monkeypatch.setattr(tkutil, "DIALOG_HOOK", hook)
    from config import settings as sm
    from tango_access.poller import Poller
    from ui import app
    settings = sm.load(["--simulate"])
    settings["api_enabled"] = False
    root = app.make_root()
    data = app._load_data()
    gw = gateway_module.make_gateway(settings, data)
    poller = Poller(gw, 0.3, 4, 20, 60)

    def step(n=10):
        for _ in range(n):
            root.update()
            time.sleep(0.03)
    yield {"app": app, "root": root, "data": data, "gw": gw, "poller": poller, "settings": settings,
           "step": step, "dialogs": dialogs, "engine": engine}
    poller.stop()
    import gc
    from widgets import images
    images.clear()
    gc.collect()
    root.destroy()


def test_main_panel_and_every_panel(env):
    app, step, poller = env["app"], env["step"], env["poller"]
    ctx = app.AppContext(env["settings"], env["data"], env["gw"], poller, None, env["root"])
    from ui.windows import MainPanel
    ctx.main = MainPanel(ctx)
    app._start_pump(env["root"], ctx)
    assert "trend" not in ctx.main.buttons                     # srv12 / srv11 have their own trend tool
    for panel in ctx.layout["panels"]:
        window = ctx.open_panel(panel["id"], ctx.main)
        assert window is not None and window.page is not None, panel["id"]
    ctx.main.open_chamber("CX1")
    ctx.main.open_chamber("FE")
    step(40)
    keys, _callbacks, devices = poller.counts()
    assert keys > 150 and devices > 80
    from widgets.indicators import ValueField

    def walk(widget):
        yield widget
        for child in widget.winfo_children():
            for item in walk(child):
                yield item
    page = ctx.windows["panel:chamber"].page                   # values arrived through the queue
    fields = [w for w in walk(page) if isinstance(w, ValueField)]
    assert len(fields) > 20 and sum(1 for f in fields if f.payload and f.payload.get("ok")) > 20
    ctx.main.force_close = True
    ctx.main.close()
    step(3)
    assert not ctx.windows and poller.counts() == (0, 0, 0)    # every reading ended with the windows


def test_read_only_disables_and_refuses(env):
    app, step = env["app"], env["step"]
    ctx = app.AppContext(env["settings"], env["data"], env["gw"], env["poller"], None, env["root"])
    window = ctx.open_panel("chamber", None, standalone=True)
    ctx.main = window
    step(5)
    from widgets import tkutil
    stop = window.page.boxes[0].stop_button
    assert not tkutil.is_enabled(stop)                          # read-only: every control disabled
    assert ctx.gateway.read_only
    window.force_close = True
    window.close()


def test_data_acquisition_flow(env):
    app, step, engine = env["app"], env["step"], env["engine"]
    env["settings"]["allow_unlock_in_ui"] = True
    gw = env["gw"]
    gw.allow_unlock = True
    ctx = app.AppContext(env["settings"], env["data"], gw, env["poller"], engine.ScanManager(gw), env["root"])
    ctx.bind_viewer = False
    # the analyser's image, as the real MBS device gives it (the simulated devices of the tests have none)
    read = gw.read_attribute

    def read_attribute(device, attribute, *a, **k):
        if attribute == "Image32":
            return {"ok": True, "value": [[float(i + j) for j in range(40)] for i in range(30)]}
        return read(device, attribute, *a, **k)
    gw.read_attribute = read_attribute
    from ui.acquisition import AcquisitionWindow
    ctx.main = win = AcquisitionWindow(ctx)
    app._start_pump(env["root"], ctx)
    for key in ["@analyser", "map_cut", "photon_energy", "spem", "focus", "beamline_alignment", "@custom",
                "@recording"]:
        assert win.open_key(key) is not None, key
        step(3)
    assert sum(1 for k in ("map_cut", "photon_energy", "spem", "focus") if "acq:" + k in ctx.windows) == 1
    analyser = win.open_key("@analyser")
    t = time.time()
    while analyser.page.last_image is None and time.time() - t < 20:
        step(5)
    assert analyser.page.last_image is not None
    page = win.open_key("map_cut").page
    gw.set_read_only(False)
    page.run._launch(False)
    t = time.time()
    while ctx.scans.is_busy() and time.time() - t < 120:
        step(5)
    status = ctx.scans.status()
    assert status["state"] == "finished" and status["done"] == status["total"] > 0
    assert os.path.exists(status["result_file"])
    step(5)
    assert "FINISHED" in page.run.state.cget("text")
    assert win.add_to_queue("map_cut", page.values())
    assert len(ctx.windows["acq:@custom"].page.table.get_children()) == 1
    win.force_close = True
    win.close()
    step(3)
    assert not ctx.windows


def test_launchers_and_viewer_command():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    from ui import viewer
    assert os.path.exists(viewer.ARPES_VIEWER)
    assert viewer.command("map_cut|Map")[-1] == "--bind=map_cut|Map"
    for name, script in (("ANTARES", "ANTARES"), ("ANTARES_Operate", "ANTARES"),
                         ("Data_Acquisition", "Data_Acquisition"), ("Data_Acquisition_Operate", "Data_Acquisition"),
                         ("Data_Viewer", "Data_Viewer")):
        sh = os.path.join(root, name + ".sh")
        assert os.access(sh, os.X_OK) and os.path.exists(os.path.join(root, script + ".pyw"))
        with open(sh) as fh:
            assert ("ANTARES_OPERATE=1" in fh.read()) == name.endswith("_Operate"), name
    assert not os.path.exists(os.path.join(root, "ANTARES_Tango_ReadOnly.sh"))
    for name in os.listdir(os.path.join(root, "apps")):
        if name.endswith(".pyw"):
            assert os.access(os.path.join(root, "apps", name[:-4] + ".sh"), os.X_OK), name


def test_tango_only_reading_by_default(monkeypatch):
    """On the servers: always Tango (whatever settings.json or --simulate say); reading only and locked by
    default; --operate / ANTARES_OPERATE=1 lets it act."""
    from config import settings as settings_module
    from ui.app import tango_settings
    monkeypatch.delenv("ANTARES_OPERATE", raising=False)
    s = tango_settings(settings_module, ["--simulate"])
    assert s["backend"] == "tango" and s["read_only"] and not s["allow_unlock_in_ui"] and not s["_operate"]
    s = tango_settings(settings_module, ["--module", "vacuum"])
    assert s["backend"] == "tango" and s["read_only"] and s["module"] == "vacuum"
    s = tango_settings(settings_module, ["--operate"])
    assert s["backend"] == "tango" and not s["read_only"] and s["allow_unlock_in_ui"] and s["_argv"] == ["--operate"]
    monkeypatch.setenv("ANTARES_OPERATE", "1")
    assert not tango_settings(settings_module, [])["read_only"]
